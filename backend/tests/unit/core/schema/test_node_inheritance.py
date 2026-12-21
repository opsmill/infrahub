from collections.abc import Callable
from dataclasses import dataclass

import pytest

from infrahub.core.constants import RelationshipCardinality, SchemaPathType
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.derivation import SchemaDerivation, SchemaValueRef
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_inheritance_handler import NodeInheritanceHandler
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.schema.section import SectionSchema

GENERIC_KIND = "TestingItem"
NODE_KIND = "TestingNote"
INHERIT_FROM_GENERIC = SchemaValueRef(
    kind=NODE_KIND, path_type=SchemaPathType.NODE, property_name="inherit_from", entry=GENERIC_KIND
)


def _build_inheritance_setup(
    *,
    interface_attr_name: str,
    interface_attr_id: str,
    node_inherited_attr_name: str,
    node_order_by: list[str] | None = None,
) -> tuple[GenericSchema, NodeSchema]:
    interface = GenericSchema(
        name="Item",
        namespace="Testing",
        attributes=[AttributeSchema(name=interface_attr_name, kind="Text")],
    )
    interface.attributes[0].id = interface_attr_id

    node = NodeSchema(
        name="Note",
        namespace="Testing",
        attributes=[AttributeSchema(name=node_inherited_attr_name, kind="Text", inherited=True)],
        order_by=node_order_by,
    )
    node.attributes[0].source_attribute_id = interface_attr_id
    return interface, node


def test_inherit_renamed_attribute_preserves_metadata_order_by_entries() -> None:
    interface, node = _build_inheritance_setup(
        interface_attr_name="title",
        interface_attr_id="attr-title",
        node_inherited_attr_name="name",
        node_order_by=["node_metadata__created_at__desc", "name__value"],
    )

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=interface)

    assert node.order_by == ["node_metadata__created_at__desc", "title__value"]


def test_inherit_renamed_attribute_only_metadata_entries_unchanged() -> None:
    interface, node = _build_inheritance_setup(
        interface_attr_name="title",
        interface_attr_id="attr-title",
        node_inherited_attr_name="name",
        node_order_by=["node_metadata__created_at", "node_metadata__updated_at__desc"],
    )

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=interface)

    assert node.order_by == ["node_metadata__created_at", "node_metadata__updated_at__desc"]


def test_inherit_renamed_attribute_rewrites_direction_suffix_entries() -> None:
    interface, node = _build_inheritance_setup(
        interface_attr_name="title",
        interface_attr_id="attr-title",
        node_inherited_attr_name="name",
        node_order_by=["name__value__desc"],
    )

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=interface)

    assert node.order_by == ["title__value__desc"]


def test_inherit_order_by_with_metadata_from_generic() -> None:
    generic = GenericSchema(
        name="Item",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text")],
        order_by=["node_metadata__created_at__desc"],
    )
    node = NodeSchema(
        name="Note",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text")],
    )

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=generic)

    assert node.order_by == ["node_metadata__created_at__desc"]


def test_concrete_order_by_not_overridden_by_generic() -> None:
    generic = GenericSchema(
        name="Item",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text")],
        order_by=["node_metadata__created_at__desc"],
    )
    node = NodeSchema(
        name="Note",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text")],
        order_by=["name__value__asc"],
    )

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=generic)

    assert node.order_by == ["name__value__asc"]


def _generic_with_sections(name: str, sections: list[SectionSchema]) -> GenericSchema:
    return GenericSchema(
        name=name,
        namespace="Testing",
        sections=sections,
        attributes=[AttributeSchema(name="name", kind="Text", section="lacp")],
    )


def test_node_without_sections_receives_the_generic_sections() -> None:
    generic = _generic_with_sections(
        name="Item",
        sections=[
            SectionSchema(name="lacp", label="LACP", order_weight=100),
            SectionSchema(name="layer2", label="Layer 2", description="Switching", collapsed=True),
        ],
    )
    node = NodeSchema(name="Note", namespace="Testing")

    NodeInheritanceHandler().inherit_sections(node=node, interfaces=[generic])

    assert node.sections == [
        SectionSchema(name="lacp", label="LACP", order_weight=100, inherited=True),
        SectionSchema(name="layer2", label="Layer 2", description="Switching", collapsed=True, inherited=True),
    ]


def test_node_section_replaces_the_generic_section_of_the_same_name_only() -> None:
    generic = _generic_with_sections(
        name="Item",
        sections=[
            SectionSchema(name="lacp", label="LACP", order_weight=100),
            SectionSchema(name="layer2", label="Layer 2", order_weight=200),
        ],
    )
    node = NodeSchema(
        name="Note",
        namespace="Testing",
        sections=[SectionSchema(name="layer2", label="Switching", collapsed=True)],
    )

    NodeInheritanceHandler().inherit_sections(node=node, interfaces=[generic])

    assert node.sections == [
        SectionSchema(name="lacp", label="LACP", order_weight=100, inherited=True),
        SectionSchema(name="layer2", label="Switching", collapsed=True),
    ]


def test_first_generic_wins_when_two_generics_declare_the_same_section() -> None:
    first = _generic_with_sections(name="Item", sections=[SectionSchema(name="lacp", label="LACP")])
    second = _generic_with_sections(
        name="Bundle", sections=[SectionSchema(name="lacp", label="Link aggregation", order_weight=100)]
    )
    node = NodeSchema(name="Note", namespace="Testing")

    NodeInheritanceHandler().inherit_sections(node=node, interfaces=[first, second])

    assert node.sections == [SectionSchema(name="lacp", label="LACP", inherited=True)]


def test_inherited_sections_come_first_in_generic_order_followed_by_node_sections() -> None:
    first = _generic_with_sections(
        name="Item",
        sections=[SectionSchema(name="layer2", label="Layer 2"), SectionSchema(name="lacp", label="LACP")],
    )
    second = _generic_with_sections(
        name="Bundle",
        sections=[
            SectionSchema(name="layer3", label="Layer 3"),
            SectionSchema(name="lacp", label="Link aggregation"),
        ],
    )
    node = NodeSchema(
        name="Note",
        namespace="Testing",
        sections=[
            SectionSchema(name="monitoring", label="Monitoring"),
            SectionSchema(name="lacp", label="Bundle settings"),
            SectionSchema(name="cabling", label="Cabling"),
        ],
    )

    NodeInheritanceHandler().inherit_sections(node=node, interfaces=[first, second])

    assert node.sections == [
        SectionSchema(name="layer2", label="Layer 2", inherited=True),
        SectionSchema(name="lacp", label="Bundle settings"),
        SectionSchema(name="layer3", label="Layer 3", inherited=True),
        SectionSchema(name="monitoring", label="Monitoring"),
        SectionSchema(name="cabling", label="Cabling"),
    ]


def test_inherited_attribute_keeps_the_generic_section() -> None:
    generic = _generic_with_sections(name="Item", sections=[SectionSchema(name="lacp", label="LACP")])
    node = NodeSchema(name="Note", namespace="Testing")

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=generic)

    attribute = node.get_attribute(name="name")
    assert attribute.inherited is True
    assert attribute.section == "lacp"


def test_locally_redeclared_attribute_keeps_its_own_section() -> None:
    generic = _generic_with_sections(name="Item", sections=[SectionSchema(name="lacp", label="LACP")])
    node = NodeSchema(
        name="Note",
        namespace="Testing",
        sections=[SectionSchema(name="layer2", label="Layer 2")],
        attributes=[AttributeSchema(name="name", kind="Text", section="layer2")],
    )

    NodeInheritanceHandler().inherit_from_interface(node=node, interface=generic)

    assert [attribute.name for attribute in node.attributes] == ["name"]
    attribute = node.get_attribute(name="name")
    assert attribute.inherited is False
    assert attribute.section == "layer2"


def test_inheriting_twice_yields_the_same_sections() -> None:
    generic = _generic_with_sections(
        name="Item",
        sections=[SectionSchema(name="lacp", label="LACP"), SectionSchema(name="layer2", label="Layer 2")],
    )
    node = NodeSchema(name="Note", namespace="Testing")
    handler = NodeInheritanceHandler()

    handler.inherit_sections(node=node, interfaces=[generic])
    first_pass = [section.duplicate() for section in node.sections]
    handler.inherit_sections(node=node, interfaces=[generic])

    assert node.sections == first_pass
    assert [section.name for section in node.sections] == ["lacp", "layer2"]


def _node_value(kind: str, property_name: str, entry: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(kind=kind, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry)


def _generic_with_owner() -> GenericSchema:
    return GenericSchema(
        name="Item",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text")],
        relationships=[RelationshipSchema(name="owner", peer="TestingPerson", cardinality=RelationshipCardinality.ONE)],
    )


def _empty_note() -> NodeSchema:
    return NodeSchema(name="Note", namespace="Testing")


def _generic_with_path_properties() -> GenericSchema:
    return GenericSchema(
        name="Item",
        namespace="Testing",
        human_friendly_id=["name__value"],
        uniqueness_constraints=[["name__value"]],
        icon="mdi:note",
        attributes=[AttributeSchema(name="name", kind="Text")],
    )


def _note_with_local_name() -> NodeSchema:
    return NodeSchema(name="Note", namespace="Testing", attributes=[AttributeSchema(name="name", kind="Text")])


def _generic_with_one_constraint_twice_in_two_orders() -> GenericSchema:
    return GenericSchema(
        name="Item",
        namespace="Testing",
        uniqueness_constraints=[["name__value", "serial__value"], ["serial__value", "name__value"]],
        attributes=[AttributeSchema(name="name", kind="Text"), AttributeSchema(name="serial", kind="Text")],
    )


def _note_with_local_name_and_serial() -> NodeSchema:
    return NodeSchema(
        name="Note",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text"), AttributeSchema(name="serial", kind="Text")],
    )


def _generic_with_renamed_title() -> GenericSchema:
    interface, _ = _build_inheritance_setup(
        interface_attr_name="title", interface_attr_id="attr-title", node_inherited_attr_name="name"
    )
    return interface


def _note_with_paths_on_inherited_name() -> NodeSchema:
    _, node = _build_inheritance_setup(
        interface_attr_name="title", interface_attr_id="attr-title", node_inherited_attr_name="name"
    )
    node.uniqueness_constraints = [["name__value"]]
    node.human_friendly_id = ["name__value"]
    node.order_by = ["name__value"]
    node.default_filter = "name__value"
    node.display_labels = ["name__value"]
    return node


def _note_with_metadata_order_by_only() -> NodeSchema:
    _, node = _build_inheritance_setup(
        interface_attr_name="title",
        interface_attr_id="attr-title",
        node_inherited_attr_name="name",
        node_order_by=["node_metadata__created_at"],
    )
    return node


def _note_with_inherited_name() -> NodeSchema:
    _, node = _build_inheritance_setup(
        interface_attr_name="name", interface_attr_id="attr-name", node_inherited_attr_name="name"
    )
    node.uniqueness_constraints = [["name__value"]]
    return node


def _generic_with_name() -> GenericSchema:
    interface, _ = _build_inheritance_setup(
        interface_attr_name="name", interface_attr_id="attr-name", node_inherited_attr_name="name"
    )
    return interface


def _generic_with_renamed_title_and_code() -> GenericSchema:
    interface = GenericSchema(
        name="Item",
        namespace="Testing",
        attributes=[AttributeSchema(name="title", kind="Text"), AttributeSchema(name="code", kind="Text")],
    )
    interface.attributes[0].id = "attr-title"
    interface.attributes[1].id = "attr-code"
    return interface


def _note_with_a_constraint_on_each_inherited_attribute() -> NodeSchema:
    node = NodeSchema(
        name="Note",
        namespace="Testing",
        attributes=[
            AttributeSchema(name="name", kind="Text", inherited=True),
            AttributeSchema(name="serial", kind="Text", inherited=True),
        ],
        uniqueness_constraints=[["name__value"], ["serial__value"]],
    )
    node.attributes[0].source_attribute_id = "attr-title"
    node.attributes[1].source_attribute_id = "attr-code"
    return node


TITLE_RENAMED_ON_GENERIC = (
    SchemaValueRef(kind=GENERIC_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="title", property_name="name"),
    INHERIT_FROM_GENERIC,
)
CODE_RENAMED_ON_GENERIC = (
    SchemaValueRef(kind=GENERIC_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="code", property_name="name"),
    INHERIT_FROM_GENERIC,
)


@dataclass(frozen=True)
class InheritFromInterfaceTestCase:
    name: str
    interface: Callable[[], GenericSchema]
    node: Callable[[], NodeSchema]
    expected: list[SchemaDerivation]


INHERIT_FROM_INTERFACE_TEST_CASES: list[InheritFromInterfaceTestCase] = [
    InheritFromInterfaceTestCase(
        name="attribute_and_relationship_of_the_generic_added_to_the_node",
        interface=_generic_with_owner,
        node=_empty_note,
        expected=[
            SchemaDerivation(
                derived=SchemaValueRef(kind=NODE_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="name"),
                sources=(
                    SchemaValueRef(kind=GENERIC_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="name"),
                    INHERIT_FROM_GENERIC,
                ),
            ),
            SchemaDerivation(
                derived=SchemaValueRef(kind=NODE_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="owner"),
                sources=(
                    SchemaValueRef(kind=GENERIC_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="owner"),
                    INHERIT_FROM_GENERIC,
                ),
            ),
        ],
    ),
    InheritFromInterfaceTestCase(
        name="properties_of_the_generic_copied_to_a_node_without_them",
        interface=_generic_with_path_properties,
        node=_note_with_local_name,
        expected=[
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="human_friendly_id"),
                sources=(_node_value(kind=GENERIC_KIND, property_name="human_friendly_id"), INHERIT_FROM_GENERIC),
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="name__value"),
                sources=(
                    _node_value(kind=GENERIC_KIND, property_name="uniqueness_constraints", entry="name__value"),
                    INHERIT_FROM_GENERIC,
                ),
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="icon"),
                sources=(_node_value(kind=GENERIC_KIND, property_name="icon"), INHERIT_FROM_GENERIC),
            ),
        ],
    ),
    InheritFromInterfaceTestCase(
        name="constraint_that_the_generic_holds_twice_in_two_orders_copied_with_one_record",
        interface=_generic_with_one_constraint_twice_in_two_orders,
        node=_note_with_local_name_and_serial,
        expected=[
            SchemaDerivation(
                derived=_node_value(
                    kind=NODE_KIND, property_name="uniqueness_constraints", entry="name__value,serial__value"
                ),
                sources=(
                    _node_value(
                        kind=GENERIC_KIND, property_name="uniqueness_constraints", entry="name__value,serial__value"
                    ),
                    INHERIT_FROM_GENERIC,
                ),
            ),
        ],
    ),
    InheritFromInterfaceTestCase(
        name="path_properties_of_the_node_rewritten_after_a_rename_on_the_generic",
        interface=_generic_with_renamed_title,
        node=_note_with_paths_on_inherited_name,
        expected=[
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="name__value"),
                sources=TITLE_RENAMED_ON_GENERIC,
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="title__value"),
                sources=TITLE_RENAMED_ON_GENERIC,
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="human_friendly_id"), sources=TITLE_RENAMED_ON_GENERIC
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="display_labels"), sources=TITLE_RENAMED_ON_GENERIC
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="order_by"), sources=TITLE_RENAMED_ON_GENERIC
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="default_filter"), sources=TITLE_RENAMED_ON_GENERIC
            ),
        ],
    ),
    InheritFromInterfaceTestCase(
        name="each_uniqueness_constraint_of_the_node_rewritten_after_the_rename_that_it_names",
        interface=_generic_with_renamed_title_and_code,
        node=_note_with_a_constraint_on_each_inherited_attribute,
        expected=[
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="code__value"),
                sources=CODE_RENAMED_ON_GENERIC,
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="name__value"),
                sources=TITLE_RENAMED_ON_GENERIC,
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="serial__value"),
                sources=CODE_RENAMED_ON_GENERIC,
            ),
            SchemaDerivation(
                derived=_node_value(kind=NODE_KIND, property_name="uniqueness_constraints", entry="title__value"),
                sources=TITLE_RENAMED_ON_GENERIC,
            ),
        ],
    ),
    InheritFromInterfaceTestCase(
        name="rename_on_the_generic_that_no_path_property_of_the_node_names",
        interface=_generic_with_renamed_title,
        node=_note_with_metadata_order_by_only,
        expected=[],
    ),
    InheritFromInterfaceTestCase(
        name="attribute_the_node_already_inherits_under_the_same_name",
        interface=_generic_with_name,
        node=_note_with_inherited_name,
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INHERIT_FROM_INTERFACE_TEST_CASES])
def test_inherit_from_interface_returns_the_values_it_changes_on_the_node(
    test_case: InheritFromInterfaceTestCase,
) -> None:
    node = test_case.node()

    derivations = NodeInheritanceHandler().inherit_from_interface(node=node, interface=test_case.interface())

    assert derivations == test_case.expected
