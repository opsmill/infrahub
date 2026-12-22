from dataclasses import dataclass

import pytest

from infrahub.core.constants import RelationshipCardinality
from infrahub.core.ownership.fields import (
    attribute_owners_change,
    diff_field_name,
    field_owners_holder,
    holder_from_field_name,
    is_owners_field_name,
    stored_holder_field_name,
)
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
)
from infrahub.core.schema import (
    AttributeSchema,
    MainSchemaTypes,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
    TemplateSchema,
)
from infrahub.core.schema.schema_branch import SchemaBranch

SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Device",
            namespace="Test",
            attributes=[AttributeSchema(name="name", kind="Text")],
            relationships=[
                RelationshipSchema(name="tags", peer="BuiltinTag", cardinality=RelationshipCardinality.MANY),
            ],
        ),
        NodeSchema(name="Tag", namespace="Builtin", attributes=[AttributeSchema(name="name", kind="Text")]),
    ],
)
TEMPLATE = TemplateSchema(name="TestDevice", namespace="Template")
"""An object template of the device kind, which gives owners to the fields of the devices."""


@pytest.fixture(scope="module")
def schema_branch() -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SCHEMA)
    schema_branch.process()
    return schema_branch


@dataclass
class RoundTripTestCase:
    name: str
    field_name: str
    target: bool = False
    """True for a holder of the owners that an object template gives."""
    field: str | None = None
    """The attribute or the relationship of the holder, and None for a holder of the node."""

    sources: bool = False
    """True for a holder of the sources of the field."""


ROUND_TRIP_TEST_CASES = [
    RoundTripTestCase(name="node", field_name="node_metadata__owners"),
    RoundTripTestCase(name="node_target", field_name="node_metadata__target_owners", target=True),
    RoundTripTestCase(name="node_sources", field_name="node_metadata__sources"),
    RoundTripTestCase(name="relationship", field_name="tags__owners", field="tags"),
    RoundTripTestCase(name="relationship_target", field_name="tags__target_owners", target=True, field="tags"),
    RoundTripTestCase(name="attribute_target", field_name="name__target_owners", target=True, field="name"),
    RoundTripTestCase(name="relationship_sources", field_name="tags__sources", field="tags", sources=True),
    RoundTripTestCase(name="node_target_sources", field_name="node_metadata__target_sources", target=True),
    RoundTripTestCase(
        name="relationship_target_sources", field_name="tags__target_sources", target=True, field="tags", sources=True
    ),
    RoundTripTestCase(
        name="attribute_target_sources", field_name="name__target_sources", target=True, field="name", sources=True
    ),
]


def _holder(test_case: RoundTripTestCase, schema_branch: SchemaBranch) -> HolderKey:
    if test_case.field is None:
        return {
            "node": NODE_HOLDER,
            "node_target": NODE_TARGET_HOLDER,
            "node_sources": NODE_SOURCES_HOLDER,
            "node_target_sources": NODE_TARGET_SOURCES_HOLDER,
        }[test_case.name]
    holder = HolderKey.for_field(
        schema=schema_branch.get(name="TestDevice", duplicate=False),
        field_name=test_case.field,
        given=test_case.target,
    )
    assert holder is not None
    return holder.sources() if test_case.sources else holder


def _schema(test_case: RoundTripTestCase, schema_branch: SchemaBranch) -> MainSchemaTypes:
    return TEMPLATE if test_case.target else schema_branch.get(name="TestDevice", duplicate=False)


def _holder_of_name(field_name: str, schema: MainSchemaTypes, schema_branch: SchemaBranch) -> HolderKey | None:
    return holder_from_field_name(field_name=field_name) or field_owners_holder(
        field_name=field_name, schema=schema, schema_branch=schema_branch
    )


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ROUND_TRIP_TEST_CASES])
def test_holder_and_field_name_map_to_each_other(test_case: RoundTripTestCase, schema_branch: SchemaBranch) -> None:
    holder = _holder(test_case=test_case, schema_branch=schema_branch)
    schema = _schema(test_case=test_case, schema_branch=schema_branch)

    field_name = stored_holder_field_name(holder=holder, schema=schema, schema_branch=schema_branch)
    assert field_name == test_case.field_name
    assert _holder_of_name(field_name=field_name, schema=schema, schema_branch=schema_branch) == holder
    assert is_owners_field_name(field_name=field_name)


@pytest.mark.parametrize(
    "holds", [pytest.param(HolderList.OWNERS, id="owners"), pytest.param(HolderList.SOURCES, id="sources")]
)
def test_owners_and_sources_of_an_attribute_have_no_reserved_field_name(
    schema_branch: SchemaBranch, holds: HolderList
) -> None:
    schema = schema_branch.get(name="TestDevice", duplicate=False)
    holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=holds, attribute="name")

    assert stored_holder_field_name(holder=holder, schema=schema, schema_branch=schema_branch) is None
    assert diff_field_name(holder=holder, kind="TestDevice", schema_branches=[schema_branch]) == "name"
    assert _holder_of_name(field_name="name", schema=schema, schema_branch=schema_branch) is None
    for suffix in ("__owners", "__sources"):
        assert _holder_of_name(field_name=f"name{suffix}", schema=schema, schema_branch=schema_branch) is None


@pytest.mark.parametrize(
    ("source_ids", "previous_source_ids", "expected"),
    [
        pytest.param(("a",), None, ("source", "a", None), id="one_source_set"),
        pytest.param(None, ("a", "b"), ("sources", None, '["a","b"]'), id="two_sources_cleared"),
        pytest.param(("b", "a"), ("a",), ("sources", '["a","b"]', '["a"]'), id="source_added"),
    ],
)
def test_changelog_gives_the_single_source_or_the_source_list_of_an_attribute(
    source_ids: tuple[str, ...] | None,
    previous_source_ids: tuple[str, ...] | None,
    expected: tuple[str, str | None, str | None],
) -> None:
    assert (
        attribute_owners_change(owner_ids=source_ids, previous_owner_ids=previous_source_ids, is_source=True)
        == expected
    )
