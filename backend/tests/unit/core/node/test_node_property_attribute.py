from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType, RelationshipCardinality
from infrahub.core.node import Node
from infrahub.core.node.node_property_attribute import DisplayLabel, HumanFriendlyIdentifier
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema
from infrahub.core.timestamp import Timestamp

SHARED_TEMPLATE = "{{ name__value }} {{ color__name__value }}"

RELATED_COLOR_SCHEMA = NodeSchema(
    name="Shirt",
    namespace="Test",
    attributes=[AttributeSchema(name="name", kind="Text")],
    relationships=[
        RelationshipSchema(name="color", peer="TestColor", cardinality=RelationshipCardinality.ONE, optional=True)
    ],
)
TEXT_COLOR_SCHEMA = NodeSchema(
    name="Pen",
    namespace="Test",
    attributes=[AttributeSchema(name="name", kind="Text"), AttributeSchema(name="color", kind="Text")],
)
COLORLESS_SCHEMA = NodeSchema(name="Glass", namespace="Test", attributes=[AttributeSchema(name="name", kind="Text")])


def test_a_template_shared_by_two_schemas_reads_the_fields_of_each_schema() -> None:
    related_color = DisplayLabel(node_schema=RELATED_COLOR_SCHEMA, template=SHARED_TEMPLATE)
    text_color = DisplayLabel(node_schema=TEXT_COLOR_SCHEMA, template=SHARED_TEMPLATE)

    assert (related_color.node_attributes, related_color.node_relationships) == (["name"], ["color"])
    assert (sorted(text_color.node_attributes), text_color.node_relationships) == (["color", "name"], [])


def test_a_template_valid_for_one_schema_is_refused_for_a_schema_without_its_field() -> None:
    DisplayLabel(node_schema=TEXT_COLOR_SCHEMA, template=SHARED_TEMPLATE)

    with pytest.raises(ValueError, match="color is neither an attribute or a relationship of TestGlass"):
        DisplayLabel(node_schema=COLORLESS_SCHEMA, template=SHARED_TEMPLATE)


@dataclass(frozen=True)
class BranchSupportCase:
    name: str
    branch_support: BranchSupportType


BRANCH_SUPPORT_CASES = [
    BranchSupportCase(name="branch_aware", branch_support=BranchSupportType.AWARE),
    BranchSupportCase(name="branch_agnostic", branch_support=BranchSupportType.AGNOSTIC),
    BranchSupportCase(name="branch_local", branch_support=BranchSupportType.LOCAL),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BRANCH_SUPPORT_CASES])
def test_the_label_attributes_keep_the_branch_support_of_their_node(case: BranchSupportCase) -> None:
    schema = NodeSchema(
        name="Mug",
        namespace="Test",
        branch=case.branch_support,
        attributes=[AttributeSchema(name="name", kind="Text")],
    )
    at = Timestamp()
    node = Node(schema=schema, branch=Branch(name="main"), at=at)

    display_label = DisplayLabel(node_schema=schema, template="name__value").get_node_attribute(node=node, at=at)
    hfid = HumanFriendlyIdentifier(node_schema=schema, template=["name__value"]).get_node_attribute(node=node, at=at)

    assert display_label.schema == schema.get_attribute(name="display_label")
    assert hfid.schema == schema.get_attribute(name="human_friendly_id")
    assert (display_label.schema.branch, hfid.schema.branch) == (case.branch_support, case.branch_support)
